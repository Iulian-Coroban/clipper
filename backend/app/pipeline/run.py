"""
Orchestratorul pipeline-ului: rulează toți pașii, în ordine, pentru un job.

Responsabil: Persoana 3 (produs).

Citește: data/jobs/{job_id}/input.mp4 (pus de endpoint-ul de upload) sau
         un transcript.json dat explicit (--transcript), caz în care
         ingest/transcribe sunt sărite.
Scrie: nimic direct — delegă fiecărui pas scrierea propriului output.

Ordinea pașilor (fiecare citește outputul pasului anterior):
    ingest -> transcribe -> segment -> select -> refine
    -> reframe -> subtitles -> render

Fiecare pas respectă regula de cache: dacă fișierul lui de output există
deja și force=False, pasul este sărit.

Progres: `on_step(step, index, total)` e apelat înainte de fiecare pas;
`on_progress(step, fraction)` (opțional) primește progresul din interiorul
pașilor care îl raportează — pașii al căror `run()` acceptă `on_progress`
(azi: ingest). Pașii fără parametrul ăsta sunt apelați exact ca înainte.

CLI:
    python -m app.pipeline.run --video path.mp4 [--job-id X] \\
        [--from-step select] [--to-step refine] [--force]
    python -m app.pipeline.run --transcript transcript.json [--job-id X]
"""

from __future__ import annotations

import argparse
import inspect
import shutil
import sys
import uuid
from collections.abc import Callable
from pathlib import Path

from app.config import Settings, get_settings
from app.pipeline import ingest, refine, reframe, render, segment, select, subtitles, transcribe

STEPS = [
    "ingest",
    "transcribe",
    "segment",
    "select",
    "refine",
    "reframe",
    "subtitles",
    "render",
]

_STEP_MODULES = {
    "ingest": ingest,
    "transcribe": transcribe,
    "segment": segment,
    "select": select,
    "refine": refine,
    "reframe": reframe,
    "subtitles": subtitles,
    "render": render,
}

OnStep = Callable[[str, int, int], None]
OnProgress = Callable[[str, float], None]


def _accepts_progress(step_run: Callable[..., None]) -> bool:
    return "on_progress" in inspect.signature(step_run).parameters


def run_pipeline(
    job_dir: Path,
    settings: Settings,
    from_step: str | None = None,
    to_step: str | None = None,
    force: bool = False,
    on_step: OnStep | None = None,
    on_progress: OnProgress | None = None,
) -> None:
    start_idx = STEPS.index(from_step) if from_step else 0
    end_idx = STEPS.index(to_step) if to_step else len(STEPS) - 1
    if start_idx > end_idx:
        raise ValueError(f"--from-step ({from_step}) e după --to-step ({to_step})")

    steps_to_run = STEPS[start_idx : end_idx + 1]
    total = len(steps_to_run)

    for index, step_name in enumerate(steps_to_run):
        if on_step is not None:
            on_step(step_name, index, total)
        step_run = _STEP_MODULES[step_name].run
        kwargs = {}
        if on_progress is not None and _accepts_progress(step_run):
            kwargs["on_progress"] = lambda fraction, step=step_name: on_progress(step, fraction)
        try:
            step_run(job_dir, settings, force, **kwargs)
        except NotImplementedError as exc:
            raise RuntimeError(f"pasul '{step_name}' nu e implementat încă") from exc


def _sync_clips_to_db_if_tracked(job_dir: Path, job_id: str) -> None:
    """Dacă `job_id` există în DB (job creat prin API/worker), reîncarcă
    clips.json în tabela Clip -- ca să vadă și API-ul/frontendul clipurile
    produse de o rulare din linia de comandă. Refolosește exact funcția pe
    care o folosește worker-ul (app.worker._load_clips_into_db), nu o copie.
    Dacă job_id nu există în DB (rulare locală, fără API), nu face nimic --
    la fel dacă baza de date nici nu există încă (CLI folosit fără ca API-ul
    sau worker-ul să fi pornit vreodată pe acest calculator: app.db.engine
    țintește un fișier/tabel care nu există, și e tratat ca "job netrackuit").
    """
    from sqlalchemy.exc import OperationalError

    from app.db import get_session
    from app.models import Job
    from app.worker import _load_clips_into_db

    try:
        with get_session() as session:
            tracked = session.get(Job, job_id) is not None
    except OperationalError:
        return
    if tracked:
        _load_clips_into_db(job_dir, job_id)


def _new_job_id() -> str:
    return uuid.uuid4().hex[:12]


def _resolve_job_dir(args: argparse.Namespace, settings: Settings) -> Path:
    job_id = args.job_id or _new_job_id()
    job_dir = Path(settings.data_dir) / "jobs" / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    if args.transcript:
        shutil.copy(args.transcript, job_dir / "transcript.json")

    if args.video:
        dest = job_dir / "input.mp4"
        if not dest.exists():
            shutil.copy(args.video, dest)

    return job_dir


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Rulează pipeline-ul Clipper pe un job")
    parser.add_argument("--video", type=Path, help="Fișierul video de intrare")
    parser.add_argument("--job-id", help="Reia un job existent (sau numește unul nou)")
    parser.add_argument("--from-step", dest="from_step", default=None, choices=STEPS)
    parser.add_argument("--to-step", dest="to_step", default=None, choices=STEPS)
    parser.add_argument("--force", action="store_true")
    parser.add_argument(
        "--transcript",
        type=Path,
        help="Copiază un transcript.json existent în job și sare peste ingest/transcribe",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    if not (args.video or args.job_id or args.transcript):
        print("Eroare: dă cel puțin unul din --video, --job-id, --transcript", file=sys.stderr)
        sys.exit(2)

    settings = get_settings()
    job_dir = _resolve_job_dir(args, settings)

    from_step = args.from_step
    if from_step is None and args.transcript:
        from_step = "segment"

    job_id = job_dir.name

    def _print_progress(step: str, index: int, total: int) -> None:
        print(f"[{index + 1}/{total}] {step}")
        if step == "reframe":  # on_step vine înainte de pas -- refine tocmai s-a terminat
            _sync_clips_to_db_if_tracked(job_dir, job_id)

    try:
        run_pipeline(
            job_dir,
            settings,
            from_step=from_step,
            to_step=args.to_step,
            force=args.force,
            on_step=_print_progress,
        )
    except RuntimeError as exc:
        print(f"Eroare: {exc}", file=sys.stderr)
        sys.exit(1)

    _sync_clips_to_db_if_tracked(job_dir, job_id)
    print(f"job_id={job_id}")


if __name__ == "__main__":
    main()
