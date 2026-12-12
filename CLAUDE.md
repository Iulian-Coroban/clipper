# Clipper — convenții pentru proiect

## Context pe acest calculator

Pe acest calculator lucrează **Iulian (rolul 2: selecție)**. Rolul și sarcinile
lui sunt descrise în [`docs/rol-2-iulian-selectie.md`](docs/rol-2-iulian-selectie.md).

Fișierele lui, pe care le poate modifica liber:
- `backend/app/pipeline/segment.py`
- `backend/app/pipeline/select.py`
- `backend/app/pipeline/refine.py`
- `backend/app/pipeline/prompts/` (`select.md`, `examples.json`)
- `eval/` (`eval_schemas.py`, `align_shorts.py`, `score.py`, `fixtures/`)
- testele pentru fișierele de mai sus (`backend/tests/`)

**Regulă:** nu modifici fișierele celorlalte roluri sau `backend/app/schemas.py`
fără să întrebi mai întâi echipa — ar crea conflicte cu Mădălin și Tănase.
Pentru context pe rolurile lor, vezi [`docs/rol-1-madalin-video.md`](docs/rol-1-madalin-video.md)
(Mădălin — video) și [`docs/rol-3-tanase-produs.md`](docs/rol-3-tanase-produs.md) (Tănase — produs).

## Convenții generale

- `backend/app/schemas.py` este sursa de adevăr pentru toate contractele JSON
  (`Meta`, `Transcript`, `Segments`, `Selection`, `Clips`, `Reframe`). Nu se
  modifică fără să anunți echipa — toți pașii pipeline-ului depind de el.
- `ground_truth.json` (folosit doar de `eval/`) are un contract separat, în
  `eval/eval_schemas.py` — nu e parte din `schemas.py`, fiindcă nu e un
  fișier produs de pipeline-ul principal.
- Fiecare pas din `backend/app/pipeline/` are semnătura
  `def run(job_dir: Path, settings: Settings, force: bool = False) -> None`.
- Fluxul de fișiere per job, în `data/jobs/{job_id}/`:
  `input.mp4 → meta.json + audio.wav → transcript.json → segments.json → selection.json → clips.json → reframe/{clip_id}.json → subs/{clip_id}.ass → out/{clip_id}.mp4 + out/{clip_id}.jpg`
- Regula de cache: un pas citește outputul pasului anterior și scrie doar al
  lui; dacă fișierul lui de output există deja și `force=False`, pasul se sare.
- CLI-ul pipeline-ului (`run.py`) folosește momentan doar `--video`, `--from`,
  `--force` (nu și `--job-id`/`--to-step`, menționate în unele docs — de
  extins de Tănase mai târziu).
- CLI-ul din `eval/`: `align_shorts.py --source --shorts --out [--threshold 70]`,
  `score.py --pred --gt [--iou 0.3] [--k 8]`.
- Comenzi utile (vezi `Makefile`):
  - `make dev` — pornește API-ul local cu `uvicorn --reload`
  - `make up` — pornește tot cu docker compose (api, worker, redis, frontend)
  - `make test` — rulează testele backend (`pytest`)
  - `make run VIDEO=... FROM=...` — rulează pipeline-ul pe un video, opțional de la un pas dat
  - `make eval JOB=...` — rulează scorurile din `eval/` pentru un job
  - `make fmt` — formatează backend-ul cu `ruff`
- Împărțirea pe echipă e detaliată în `README.md`, secțiunea „Împărțirea pe echipă”.
