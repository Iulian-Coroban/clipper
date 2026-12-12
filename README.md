# Clipper

Tool care primește un video lung cu voce (podcast, interviu, episoade
„Poligraf” ale lui Selly, în română, cu mai mulți vorbitori) și generează
automat clipuri verticale 9:16 pentru TikTok/Reels/Shorts. Pipeline-ul
transcrie video-ul cu WhisperX (timestamp pe cuvânt + diarizare), selectează
cele mai bune momente cu Claude pe baza transcriptului, reîncadrează video-ul
pe față cu MediaPipe, arde subtitrări `.ass` cu ffmpeg și propune hook,
descriere și hashtag-uri pentru fiecare clip.

## Ce am pregătit înainte de hackathon

Înainte de începerea hackathon-ului (12.12.2026, ora 10:00) am pregătit doar
documente de planificare — idei, schițe, cercetare — fără cod:

- [`docs/despre-tool.md`](docs/despre-tool.md) — documentul de referință al
  proiectului (ce face, cum funcționează, arhitectură, decizii de design)
- [`docs/rol-1-madalin-video.md`](docs/rol-1-madalin-video.md),
  [`docs/rol-2-iulian-selectie.md`](docs/rol-2-iulian-selectie.md),
  [`docs/rol-3-tanase-produs.md`](docs/rol-3-tanase-produs.md) — sarcinile
  fiecărui membru al echipei

Tot codul din acest repo (scheletul proiectului, implementările, testele)
este scris după 12.12.2026, ora 10:00, în timpul evenimentului.

## Arhitectură — fluxul de fișiere din pipeline

Fiecare job are propriul director `data/jobs/{job_id}/`. Fiecare pas citește
outputul pasului anterior și scrie doar fișierul lui; dacă outputul există
deja, pasul se sare (cache).

```
input.mp4
   │  ingest.py
   ▼
meta.json + audio.wav
   │  transcribe.py
   ▼
transcript.json
   │  segment.py
   ▼
segments.json
   │  select.py  (Claude)
   ▼
selection.json
   │  refine.py
   ▼
clips.json
   │  reframe.py (MediaPipe)      │  subtitles.py
   ▼                              ▼
reframe/{clip_id}.json        subs/{clip_id}.ass
   │                              │
   └────────────┬─────────────────┘
                 │  render.py (ffmpeg)
                 ▼
     out/{clip_id}.mp4 + out/{clip_id}.jpg
```

## Contractele JSON

Definite în `backend/app/schemas.py` (sursa de adevăr). Exemple:

**meta.json** (`Meta`)
```json
{"duration": 3640.2, "width": 1920, "height": 1080, "fps": 25.0, "has_audio": true}
```

**transcript.json** (`Transcript`)
```json
{
  "language": "ro",
  "duration": 612.4,
  "words": [
    { "w": "Salut", "start": 0.0, "end": 0.4, "speaker": "SPEAKER_00", "score": 0.98 }
  ]
}
```

**segments.json** (`Segments`)
```json
{
  "segments": [
    { "id": "seg_0", "start": 0.0, "end": 3.2, "speaker": "SPEAKER_00", "text": "Salut tuturor, bine ați venit." }
  ]
}
```

**selection.json** (`Selection`)
```json
{
  "clips": [
    {
      "segments": ["seg_12", "seg_13", "seg_14"],
      "hook": "Nu o să ghiciți ce a urmat.",
      "caption": "Momentul în care totul s-a schimbat.",
      "hashtags": ["#podcast", "#romania", "#poligraf"],
      "reason": "Conține o revelație neașteptată și un conflict clar.",
      "score": 0.91
    }
  ]
}
```

**clips.json** (`Clips`)
```json
{
  "clips": [
    {
      "id": "clip_0",
      "start": 142.0,
      "end": 171.5,
      "segments": ["seg_12", "seg_13", "seg_14"],
      "hook": "Nu o să ghiciți ce a urmat.",
      "caption": "Momentul în care totul s-a schimbat.",
      "hashtags": ["#podcast", "#romania", "#poligraf"],
      "reason": "Conține o revelație neașteptată și un conflict clar.",
      "score": 0.91
    }
  ]
}
```

**reframe/{clip_id}.json** (`Reframe`)
```json
{
  "mode": "face",
  "src_w": 1920,
  "src_h": 1080,
  "crop_w": 608,
  "crop_h": 1080,
  "keyframes": [
    { "t": 0.0, "x": 640.0 },
    { "t": 5.0, "x": 700.0 }
  ]
}
```

**ground_truth.json** (`GroundTruth`, definit separat în `eval/eval_schemas.py` —
nu e un contract al pipeline-ului principal, doar un artefact al evaluării)
```json
{
  "clips": [
    { "start": 142.0, "end": 171.5, "match_score": 92.0 }
  ]
}
```

## Structura repo-ului

```
clipper/
├── README.md                     # acest fișier
├── CLAUDE.md                     # convenții pe scurt pentru echipă
├── Makefile                      # comenzi: dev, up, test, run, eval, fmt
├── docker-compose.yml            # servicii: api, worker, redis, frontend
├── .env.example                  # toate variabilele de mediu, fără valori secrete
├── .gitignore
├── docs/                         # documentele de planificare (vezi mai sus)
│   ├── despre-tool.md
│   ├── rol-1-madalin-video.md
│   ├── rol-2-iulian-selectie.md
│   └── rol-3-tanase-produs.md
├── backend/
│   ├── pyproject.toml            # dependențe (separate: de bază / ml / dev)
│   ├── Dockerfile                # instalează ffmpeg + font cu diacritice
│   └── app/
│       ├── main.py               # FastAPI, /api/health, include routerele
│       ├── config.py             # Settings (pydantic-settings)
│       ├── db.py                 # conexiunea SQLModel/SQLite
│       ├── models.py             # modelele SQLModel: Job, Clip
│       ├── schemas.py            # sursa de adevăr pentru contractele JSON
│       ├── worker.py             # worker RQ care rulează pipeline-ul
│       ├── api/
│       │   ├── jobs.py           # POST /api/jobs, GET /api/jobs/{id}, .../clips, .../transcript
│       │   └── clips.py          # PATCH /api/clips/{id}
│       └── pipeline/
│           ├── run.py            # orchestrează toți pașii, în ordine
│           ├── ingest.py         # input.mp4 -> meta.json + audio.wav
│           ├── transcribe.py     # audio.wav -> transcript.json (WhisperX)
│           ├── segment.py        # transcript.json -> segments.json
│           ├── select.py         # segments.json -> selection.json (Claude)
│           ├── refine.py         # selection.json -> clips.json
│           ├── reframe.py        # clips.json -> reframe/{clip_id}.json (MediaPipe)
│           ├── subtitles.py      # clips.json -> subs/{clip_id}.ass
│           ├── render.py         # -> out/{clip_id}.mp4 + out/{clip_id}.jpg (ffmpeg)
│           └── prompts/
│               ├── select.md     # promptul folosit în select.py
│               └── examples.json # few-shot examples pentru select.py
├── frontend/                     # Vite + React + TypeScript + Tailwind
│   └── src/
│       ├── api.ts                # client fetch către backend
│       ├── pages/
│       │   ├── Upload.tsx        # upload video, pornește jobul
│       │   └── Job.tsx           # progres + listă de clipuri
│       └── components/
│           ├── ClipCard.tsx      # un clip (preview, hook, caption, hashtags)
│           ├── ClipEditor.tsx    # editare hook/caption/hashtags
│           └── StepProgress.tsx  # progresul pașilor pipeline-ului
├── eval/
│   ├── eval_schemas.py           # contractul pentru ground_truth.json
│   ├── align_shorts.py           # aliniază shorts-uri reale cu transcriptul (`--source --shorts --out`)
│   ├── score.py                  # calculează IoU/precision/recall (`--pred --gt`)
│   └── fixtures/                 # transcripturi de test
└── data/                         # output-ul joburilor (ignorat de git, cu excepția .gitkeep)
```

## Setup

### Cerințe
- Python 3.11
- Node 20+
- ffmpeg instalat în sistem
- GPU cu CUDA (opțional, dar recomandat pentru WhisperX — altfel `WHISPER_DEVICE=cpu`)
- Cont Hugging Face, cu token (`HF_TOKEN`) și acceptarea termenilor pentru
  modelele de diarizare `pyannote` (pyannote/speaker-diarization,
  pyannote/segmentation) pe huggingface.co

### Local

```bash
cp .env.example .env   # completează ANTHROPIC_API_KEY, HF_TOKEN etc.

cd backend
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"          # fără dependențele ML (whisperx, mediapipe)
pip install -e ".[ml]"           # doar pe maşina/persoana care rulează pipeline-ul video
pytest
uvicorn app.main:app --reload    # sau: make dev

cd ../frontend
npm install
npm run dev
```

### Cu Docker

```bash
cp .env.example .env
docker compose up --build        # sau: make up
```

## Împărțirea pe echipă

- **Persoana 1 — video** (Mădălin): `backend/app/pipeline/ingest.py`, `transcribe.py`,
  `reframe.py`, `subtitles.py`, `render.py` — detalii în [`docs/rol-1-madalin-video.md`](docs/rol-1-madalin-video.md)
- **Persoana 2 — selecție** (Iulian): `backend/app/pipeline/segment.py`, `select.py`,
  `refine.py`, `backend/app/pipeline/prompts/`, `eval/` — detalii în [`docs/rol-2-iulian-selectie.md`](docs/rol-2-iulian-selectie.md)
- **Persoana 3 — produs** (Tănase): `backend/app/api/`, `worker.py`, `db.py`,
  `models.py`, `main.py`, `frontend/` — detalii în [`docs/rol-3-tanase-produs.md`](docs/rol-3-tanase-produs.md)

## Reguli de lucru

- Un branch per feature, PR în `main` (fără push direct pe `main`).
- Nu modifici `backend/app/schemas.py` fără să anunți echipa — toți pașii
  pipeline-ului depind de contractele de acolo.
