"""
Orchestratorul pipeline-ului: rulează toți pașii, în ordine, pentru un job.

Citește: data/jobs/{job_id}/input.mp4 (pus de endpoint-ul de upload).
Scrie: nimic direct — delegă fiecărui pas scrierea propriului output.

Ordinea pașilor (fiecare citește outputul pasului anterior):
    ingest -> transcribe -> segment -> select -> refine
    -> reframe -> subtitles -> render

Fiecare pas respectă regula de cache: dacă fișierul lui de output există
deja și force=False, pasul este sărit.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from app.config import Settings, get_settings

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


def run_all(job_dir: Path, settings: Settings, force: bool = False, from_step: str | None = None) -> None:
    # TODO: pentru fiecare nume de pas din STEPS (eventual începând de la `from_step`),
    #       importă modulul app.pipeline.<pas> și apelează <pas>.run(job_dir, settings, force)
    # TODO: actualizează statusul jobului (app.models.Job) înainte/după fiecare pas
    raise NotImplementedError


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Rulează pipeline-ul Clipper pe un video")
    parser.add_argument("--video", required=True, help="Calea către fișierul video de intrare")
    parser.add_argument("--from", dest="from_step", default=None, choices=STEPS)
    parser.add_argument("--force", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    settings = get_settings()
    # TODO: determină job_dir din --video (creează un job nou sau găsește unul existent)
    # TODO: copiază/legă video-ul ca data/jobs/{job_id}/input.mp4 dacă nu există deja
    # TODO: apelează run_all(job_dir, settings, force=args.force, from_step=args.from_step)
    raise NotImplementedError


if __name__ == "__main__":
    main()
