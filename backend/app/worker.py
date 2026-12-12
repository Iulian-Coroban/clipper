"""
Worker RQ care consumă joburi din Redis și rulează pipeline-ul
(app.pipeline.run.run_pipeline) pentru fiecare job.

Responsabil: Persoana 3 (produs).

Progres: pondere pe pași, nu procent egal — transcribe și render durează
cel mai mult (transcribe 40%, render 30%, restul celor 6 pași câte 5%).
`on_step` e apelat ÎNAINTE de fiecare pas, deci progresul reflectă câtă
muncă s-a terminat deja.

Pornire: `python -m app.worker` (vezi docker-compose.yml, serviciul `worker`).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from redis import Redis
from rq import Worker

from app.config import get_settings
from app.db import get_session
from app.models import Clip, Job
from app.pipeline.run import STEPS, run_pipeline
from app.queue import get_queue
from app.schemas import Clips, read_json

logger = logging.getLogger(__name__)

STEP_WEIGHTS: dict[str, float] = {
    "ingest": 5,
    "transcribe": 40,
    "segment": 5,
    "select": 5,
    "refine": 5,
    "reframe": 5,
    "subtitles": 5,
    "render": 30,
}

_PROGRESS_BEFORE: dict[str, float] = {}
_acc = 0.0
for _step in STEPS:
    _PROGRESS_BEFORE[_step] = _acc
    _acc += STEP_WEIGHTS[_step]


def _update_job(job_id: str, **fields: object) -> None:
    with get_session() as session:
        job = session.get(Job, job_id)
        if job is None:
            logger.warning("job inexistent în DB: %s", job_id)
            return
        for key, value in fields.items():
            setattr(job, key, value)
        session.add(job)
        session.commit()


def _on_step(job_id: str):
    def _callback(step: str, index: int, total: int) -> None:
        _update_job(job_id, step=step, progress=_PROGRESS_BEFORE.get(step, 0.0))

    return _callback


def process_job(job_id: str) -> None:
    settings = get_settings()

    with get_session() as session:
        job = session.get(Job, job_id)
        if job is None:
            logger.error("process_job: job inexistent: %s", job_id)
            return
        job.status = "running"
        job.error = None
        session.add(job)
        session.commit()
        mode = job.mode

    job_dir = Path(settings.data_dir) / "jobs" / job_id
    from_step = "segment" if mode == "transcript" else None

    try:
        run_pipeline(job_dir, settings, from_step=from_step, on_step=_on_step(job_id))
    except Exception as exc:
        logger.exception("job %s a eșuat", job_id)
        # clips.json poate exista deja (refine a mers) chiar dacă un pas de
        # mai departe (reframe/subtitles/render) nu e implementat încă --
        # vrem ca GET /clips să arate ce avem, nu să fie gol.
        _load_clips_into_db(job_dir, job_id)
        _update_job(job_id, status="failed", error=str(exc))
        return

    _load_clips_into_db(job_dir, job_id)
    _update_job(job_id, status="done", step=None, progress=100.0)


def rerender_clip(job_id: str, clip_id: str) -> None:
    """Re-randează un singur clip: reframe -> subtitles -> render.

    Azi pașii ăștia sunt încă NotImplementedError (sunt ai lui Mădălin) —
    funcția e scrisă ca să existe firul de la PATCH până la coadă; eșecul
    e normal până se implementează reframe/subtitles/render.
    """
    settings = get_settings()
    job_dir = Path(settings.data_dir) / "jobs" / job_id
    try:
        run_pipeline(job_dir, settings, from_step="reframe", to_step="render", force=True)
    except Exception as exc:
        logger.exception("rerender_clip(%s, %s) a eșuat", job_id, clip_id)
        _update_job(job_id, error=str(exc))
        raise


def _load_clips_into_db(job_dir: Path, job_id: str) -> None:
    clips_path = job_dir / "clips.json"
    if not clips_path.exists():
        return

    clips = read_json(clips_path, Clips).clips
    with get_session() as session:
        for c in clips:
            row_id = f"{job_id}_{c.id}"
            row = session.get(Clip, row_id)
            if row is None:
                row = Clip(id=row_id, job_id=job_id, version=1)
            row.start = c.start
            row.end = c.end
            row.segments = json.dumps(c.segments, ensure_ascii=False)
            row.hook = c.hook
            row.caption = c.caption
            row.hashtags = json.dumps(c.hashtags, ensure_ascii=False)
            row.reason = c.reason
            row.score = c.score
            session.add(row)
        session.commit()


def main() -> None:
    settings = get_settings()
    redis_conn = Redis.from_url(settings.redis_url)
    worker = Worker([get_queue()], connection=redis_conn)
    worker.work()


if __name__ == "__main__":
    main()
