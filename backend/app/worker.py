"""
Worker RQ care consumă joburi din Redis și rulează pipeline-ul
(app.pipeline.run.run_pipeline) pentru fiecare job.

Responsabil: Persoana 3 (produs).

Progres: pondere pe pași, nu procent egal. Primele 5% = jobul a fost preluat.
Ponderile vin din timpii măsurați pe ep2 (20 min, 4K AV1, fără re-encodare la
ingest): ingest 3 s, transcribe 494 s, reframe ~7 s/clip, render ~8 s/clip;
pentru 8 clipuri + select (Claude, ~30–60 s), transcribe e ~75% din timp.
`on_step` e apelat ÎNAINTE de fiecare pas, deci progresul reflectă câtă
muncă s-a terminat deja; în interiorul pașilor care raportează progres
(azi: ingest), `on_progress` mută bara în intervalul pasului, cu cel mult o
scriere în DB pe secundă.

Pornire: `python -m app.worker` (vezi docker-compose.yml, serviciul `worker`).
"""

from __future__ import annotations

import json
import logging
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from redis import Redis
from rq import Worker
from sqlmodel import select as sql_select

from app.config import get_settings
from app.db import get_session
from app.models import Clip, Job
from app.pipeline import eta, proxy
from app.pipeline.run import STEPS, run_pipeline
from app.queue import get_queue
from app.schemas import Clips, read_json

logger = logging.getLogger(__name__)

PROGRESS_START = 5.0  # jobul a fost preluat de worker

STEP_WEIGHTS: dict[str, float] = {
    "ingest": 2,
    "transcribe": 63,
    "segment": 2,
    "select": 8,
    "refine": 2,
    "reframe": 8,
    "subtitles": 2,
    "render": 8,
}

PROGRESS_MIN_INTERVAL_S = 1.0  # cel mult o scriere de progres în DB pe secundă

_PROGRESS_BEFORE: dict[str, float] = {}
_acc = PROGRESS_START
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
        job.updated_at = datetime.now(UTC)
        session.add(job)
        session.commit()


def _eta_seconds(job_id: str, step: str, fraction: float) -> float | None:
    """Timpul rămas estimat (app.pipeline.eta); None dacă nu se poate estima."""
    settings = get_settings()
    return eta.remaining_s(Path(settings.data_dir) / "jobs" / job_id, settings, step, fraction)


PROXY_AFTER_STEP = "transcribe"  # proxy-ul pornește când s-a terminat pasul ăsta


def _enqueue_proxy(job_id: str) -> None:
    """Pune în coadă proxy.mp4 (480p) pentru editor. Nu trebuie să oprească pipeline-ul."""
    try:
        get_queue().enqueue("app.worker.generate_proxy", job_id, job_timeout=3600)
    except Exception:
        logger.warning("nu am putut pune în coadă proxy-ul pentru %s", job_id, exc_info=True)


def _on_step(job_id: str, with_proxy: bool = False, enqueue_proxy=_enqueue_proxy):
    proxy_queued = not with_proxy
    after = STEPS.index(PROXY_AFTER_STEP)

    def _callback(step: str, index: int, total: int) -> None:
        nonlocal proxy_queued
        # on_step vine ÎNAINTE de fiecare pas: primul pas de după transcribe = transcribe gata.
        if not proxy_queued and STEPS.index(step) > after:
            proxy_queued = True
            enqueue_proxy(job_id)
        _update_job(
            job_id,
            step=step,
            progress=_PROGRESS_BEFORE.get(step, 0.0),
            eta_seconds=_eta_seconds(job_id, step, 0.0),
        )

    return _callback


def generate_proxy(job_id: str) -> None:
    """Job RQ: proxy.mp4 pentru ClipEditor (vezi app/pipeline/proxy.py).

    Cu un singur worker, rulează după ce process_job s-a terminat (RQ ia joburile
    pe rând); cu doi worker-i, în paralel cu restul pipeline-ului.
    """
    settings = get_settings()
    job_dir = Path(settings.data_dir) / "jobs" / job_id
    try:
        proxy.run(job_dir, settings)
    except Exception:
        # Proxy-ul e un confort pentru editor: dacă pică, clipurile rămân valide.
        logger.exception("generate_proxy(%s) a eșuat", job_id)


def step_progress(step: str, fraction: float) -> float:
    """Procentul din bară pentru `fraction` (0–1) din pasul `step`."""
    start = _PROGRESS_BEFORE.get(step, 0.0)
    fraction = min(max(fraction, 0.0), 1.0)
    return round(start + STEP_WEIGHTS.get(step, 0.0) * fraction, 1)


def _on_progress(job_id: str, clock=time.monotonic):
    last_write: float | None = None
    last_value: float | None = None

    def _callback(step: str, fraction: float) -> None:
        nonlocal last_write, last_value
        value = step_progress(step, fraction)
        now = clock()
        if value == last_value:
            return
        if last_write is not None and now - last_write < PROGRESS_MIN_INTERVAL_S:
            return
        _update_job(job_id, progress=value, eta_seconds=_eta_seconds(job_id, step, fraction))
        last_write, last_value = now, value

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
        job.updated_at = datetime.now(UTC)
        session.add(job)
        session.commit()
        mode = job.mode

    job_dir = Path(settings.data_dir) / "jobs" / job_id
    from_step = "segment" if mode == "transcript" else None

    try:
        run_pipeline(
            job_dir,
            settings,
            from_step=from_step,
            on_step=_on_step(job_id, with_proxy=mode != "transcript"),
            on_progress=_on_progress(job_id),
        )
    except Exception as exc:
        logger.exception("job %s a eșuat", job_id)
        # clips.json poate exista deja (refine a mers) chiar dacă un pas de
        # mai departe (reframe/subtitles/render) nu e implementat încă --
        # vrem ca GET /clips să arate ce avem, nu să fie gol.
        _load_clips_into_db(job_dir, job_id)
        _update_job(job_id, status="failed", error=str(exc), eta_seconds=None)
        return

    _load_clips_into_db(job_dir, job_id)
    _update_job(job_id, status="done", step=None, progress=100.0, eta_seconds=0.0)


def _clip_outputs(job_dir: Path, clip_id: str) -> list[Path]:
    """Fișierele produse de reframe/subtitles/render pentru un singur clip."""
    return [
        job_dir / "reframe" / f"{clip_id}.json",
        job_dir / "subs" / f"{clip_id}.ass",
        job_dir / "out" / f"{clip_id}.mp4",
        job_dir / "out" / f"{clip_id}.jpg",
    ]


def rerender_clip(job_id: str, clip_id: str) -> None:
    """Re-randează UN singur clip: reframe -> subtitles -> render.

    Înainte rula cu force=True, adică refăcea toate clipurile jobului ca să
    schimbe unul. Acum ștergem doar fișierele clipului editat și rulăm fără
    force: cache-ul per clip din reframe/subtitles/render sare peste celelalte
    clipuri, iar fișierele lor rămân neatinse.

    job.error se golește la început, ca frontendul (waitForRerender) să
    recunoască un eșec nou chiar dacă are același mesaj ca unul vechi.
    """
    settings = get_settings()
    job_dir = Path(settings.data_dir) / "jobs" / job_id
    _update_job(job_id, error=None)
    for path in _clip_outputs(job_dir, clip_id):
        path.unlink(missing_ok=True)
    try:
        run_pipeline(job_dir, settings, from_step="reframe", to_step="render", force=False)
    except Exception as exc:
        logger.exception("rerender_clip(%s, %s) a eșuat", job_id, clip_id)
        _update_job(job_id, error=str(exc))
        raise


STALE_RUNNING_AFTER_S = 3600  # peste atât fără nicio actualizare = abandonat
STALE_RUNNING_ERROR = "întrerupt (worker repornit)"


def mark_stale_jobs_failed(threshold_s: float = STALE_RUNNING_AFTER_S) -> int:
    """Marchează ca "failed" joburile "queued"/"running" fără nicio actualizare
    de peste `threshold_s` secunde (worker omorât/repornit în timpul lor, sau
    niciodată preluate din coadă). Apelată la fiecare GET /api/jobs (listă),
    nu doar la pornirea worker-ului -- se auto-corectează chiar dacă worker-ul
    nu repornește curând. Întoarce câte joburi au fost marcate.
    """
    cutoff = datetime.now(UTC) - timedelta(seconds=threshold_s)
    marked = 0
    with get_session() as session:
        candidates = session.exec(
            sql_select(Job).where(Job.status.in_(("queued", "running")))
        ).all()
        for job in candidates:
            updated_at = job.updated_at
            if updated_at is not None and updated_at.tzinfo is None:
                updated_at = updated_at.replace(tzinfo=UTC)
            if updated_at is None or updated_at < cutoff:
                job.status = "failed"
                job.error = STALE_RUNNING_ERROR
                job.updated_at = datetime.now(UTC)
                session.add(job)
                marked += 1
        if marked:
            session.commit()
    return marked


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
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    main()
