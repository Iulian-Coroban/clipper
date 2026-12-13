# Rolul 3 — Tănase: Produsul (ce vede utilizatorul și juriul)

> **Notă (13.12.2026):** document de planificare, scris înainte de
> implementare. Versiunea finală diferă în câteva puncte: selecția folosește
> `claude-haiku-5-5` cu ieșire JSON cu schemă (nu tool use / Sonnet),
> detecția feței folosește YuNet (nu MediaPipe), iar diarizarea nu e
> implementată. Descrierea actuală, cu rezultatele evaluării, e în
> [`README.md`](../README.md).

> **Pe scurt:** tu legi toate piesele într-o aplicație folosibilă: orchestratorul pipeline-ului, backend-ul cu coada de joburi, interfața web și demo-ul.
> Fără partea ta, avem niște scripturi care merg în terminal. Cu ea, avem un produs pe care juriul îl poate folosi.

---

## 1. Unde te încadrezi

```
┌──────────── Frontend (React) ────────────┐
│  Upload  →  Job (progres)  →  Clipuri     │
│                               └ Editor    │
└──────────────┬───────────────────────────┘
               │ HTTP (fetch, polling)
┌──────────────▼───────────────────────────┐
│  FastAPI  (api/jobs.py, api/clips.py)     │
│  SQLite   (Job, Clip)                     │
│  /media → fișierele din data/             │
└──────────────┬───────────────────────────┘
               │ enqueue(job_id)
┌──────────────▼───────────────────────────┐
│  Redis  ←→  RQ worker (worker.py)         │
│             └─► pipeline/run.py           │
│                  ingest → transcribe      │  ← Mădălin
│                  → segment → select       │  ← Iulian
│                  → refine                 │  ← Iulian
│                  → reframe → subtitles    │  ← Mădălin
│                  → render                 │  ← Mădălin
└──────────────────────────────────────────┘
```

Tu deții **tot ce e în jurul** pașilor pipeline-ului: cine îi pornește, cum se raportează progresul, cum ajung rezultatele la utilizator.

---

## 2. Fișierele tale

| Fișier | Ce face |
|---|---|
| `backend/app/pipeline/run.py` | Orchestratorul: rulează pașii în ordine + CLI |
| `backend/app/main.py` | Aplicația FastAPI |
| `backend/app/config.py` | Setările din `.env` |
| `backend/app/db.py`, `models.py` | Baza de date: Job, Clip |
| `backend/app/worker.py` | Funcția rulată de RQ pentru fiecare job |
| `backend/app/api/jobs.py`, `clips.py` | Endpoint-urile |
| `frontend/` | Toată interfața |
| `docker-compose.yml`, `Makefile`, `Dockerfile`-uri | Rularea întregului proiect |

---

## 3. Tehnologii

| Tehnologie | La ce o folosești |
|---|---|
| **FastAPI** + **uvicorn** | API-ul HTTP |
| **SQLModel** + **SQLite** | Baza de date (fără server separat — un fișier) |
| **pydantic-settings** | Config din `.env` |
| **Redis** + **RQ** | Coada de joburi: procesarea durează minute, deci nu rulează în request |
| **React** + **Vite** + **TypeScript** | Frontend |
| **Tailwind CSS** | Stilizare rapidă |
| **Docker Compose** | api + worker + redis + frontend dintr-o comandă |

---

## 4. Pas cu pas

### 4.1 `run.py` — orchestratorul (primul lucru, îl folosește toată echipa)

**Ce face:** rulează pașii pipeline-ului în ordine, sare peste ce e deja în cache, permite pornirea și oprirea la un pas anume.

```python
STEPS = [
    ("ingest", ingest.run),
    ("transcribe", transcribe.run),
    ("segment", segment.run),
    ("select", select.run),
    ("refine", refine.run),
    ("reframe", reframe.run),
    ("subtitles", subtitles.run),
    ("render", render.run),
]

def run_pipeline(job_dir, settings, from_step=None, to_step=None, force=False,
                 on_step=None):
    # on_step(step_name, index, total) → callback pentru progres (worker-ul îl folosește)
    ...
```

**CLI** (cu `argparse`):
```bash
python -m app.pipeline.run --video path.mp4 [--job-id X] [--from-step select] [--to-step refine] [--force]
```
- Dacă dai `--video` fără `--job-id`, creează un job nou și copiază video-ul în `data/jobs/{id}/input.mp4`.
- `--force` se aplică doar pașilor din intervalul cerut.

**De ce e prioritar:** Mădălin și Iulian îl folosesc ca să-și testeze pașii. Fă-l în primele ore, chiar dacă pașii lor încă aruncă `NotImplementedError`.

---

### 4.2 Baza de date — `models.py`, `db.py`

```python
class Job(SQLModel, table=True):
    id: str = Field(primary_key=True)          # uuid scurt
    filename: str
    status: str = "queued"                     # queued | running | done | failed
    step: str | None = None                    # pasul curent
    progress: int = 0                          # 0–100
    error: str | None = None
    created_at: datetime

class Clip(SQLModel, table=True):
    id: str = Field(primary_key=True)          # f"{job_id}_{clip_id}"
    job_id: str = Field(foreign_key="job.id")
    clip_id: str                               # "c1"
    start: float
    end: float
    hook: str
    caption: str
    hashtags: str                              # JSON serializat
    reason: str
    score: float
    version: int = 1                           # crește la fiecare re-render (cache-busting în frontend)
```

**Sursa de adevăr pentru clipuri:** `clips.json`. După pasul `refine`, worker-ul îl citește și creează rândurile `Clip`. Când utilizatorul editează un clip, actualizezi **și** DB-ul, **și** `clips.json`, ca pipeline-ul să re-randeze corect.

---

### 4.3 `worker.py` — coada de joburi

**De ce coadă:** procesarea unui episod durează minute. Un request HTTP nu poate sta deschis atât. API-ul pune jobul în coadă și răspunde imediat; worker-ul îl procesează separat.

```python
# în api/jobs.py
from redis import Redis
from rq import Queue

queue = Queue(connection=Redis.from_url(settings.REDIS_URL))
queue.enqueue("app.worker.process_job", job_id, job_timeout=3 * 3600)
```

```python
# worker.py
def process_job(job_id: str) -> None:
    # 1. status = running
    # 2. run_pipeline(..., on_step=actualizează step + progress în DB)
    # 3. după refine: citește clips.json → creează rânduri Clip
    # 4. status = done
    # la excepție: status = failed, error = mesaj + traceback scurt
```

Pornire: `rq worker --url $REDIS_URL` (în docker-compose e un serviciu separat).

**Progres:** cel mai simplu e procent pe pași (8 pași → +12% fiecare). Mai realist: transcrierea și render-ul durează cel mai mult, deci dă-le ponderi mai mari (de ex. transcribe 40%, render 30%).

**Re-render la editare:** un job separat în coadă, `rerender_clip(job_id, clip_id)`, care rulează doar `reframe → subtitles → render` pentru acel clip.

---

### 4.4 API — `api/jobs.py`, `api/clips.py`

| Metodă | Rută | Ce face |
|---|---|---|
| `GET` | `/api/health` | `{"ok": true}` |
| `POST` | `/api/jobs` | Upload multipart → salvează `input.mp4`, creează Job, pune în coadă → `{"id": ...}` |
| `GET` | `/api/jobs/{id}` | `{status, step, progress, error}` |
| `GET` | `/api/jobs/{id}/clips` | Lista de clipuri cu `video_url`, `thumb_url` |
| `GET` | `/api/jobs/{id}/transcript` | Transcriptul (pentru editor) |
| `PATCH` | `/api/clips/{id}` | Modifică `start`/`end`/`hook`/`caption` → re-render dacă s-au schimbat timpii |

**Fișiere statice:**
```python
app.mount("/media", StaticFiles(directory=settings.DATA_DIR), name="media")
# video_url = f"/media/jobs/{job_id}/out/{clip_id}.mp4?v={clip.version}"
```
`?v=` forțează browserul să încarce versiunea nouă după un re-render.

**Upload mare:** episoadele pot avea câțiva GB. Salvează fișierul **pe bucăți** (stream din `UploadFile` pe disc), nu cu `await file.read()` care încarcă tot în RAM.

**CORS:** permite originea frontend-ului în dezvoltare (`http://localhost:5173`).

**Validare la PATCH:** `start < end`, durata între 5 și 90 s, în interiorul duratei episodului.

---

### 4.5 Frontend

**`api.ts`** — toate apelurile HTTP într-un singur loc, cu tipuri TypeScript care oglindesc `schemas.py`.

**Pagina `Upload`:**
- drag & drop + buton de selectare;
- bară de progres a upload-ului (`XMLHttpRequest` cu `upload.onprogress` — `fetch` nu dă progres la upload);
- după upload → redirect la `/jobs/{id}`.

**Pagina `Job`:**
- **polling** la 2 s pe `GET /api/jobs/{id}` cât timp `status` e `queued`/`running`;
- **`StepProgress`**: pașii afișați ca listă cu stare (✓ gata, ● în curs, ○ în așteptare), cu nume pe înțelesul utilizatorului: „Extragem audio”, „Transcriem”, „Alegem momentele”, „Încadrăm”, „Adăugăm subtitrări”, „Randăm clipurile”;
- la `done` → grila de clipuri; la `failed` → mesaj de eroare clar.

**`ClipCard`:**
- player video vertical (`<video controls playsInline>` cu `poster` = thumbnail);
- hook (titlu), caption cu buton **„Copiază”**, hashtag-uri;
- **„De ce l-am ales”**: câmpul `reason` (contează mult la demo);
- scor, durată, buton **„Descarcă”**, buton **„Editează”**.

**`ClipEditor`** (modal sau panou lateral):
- start/end cu input numeric + butoane **−1 s / +1 s**;
- **transcriptul din jurul clipului**: textul din intervalul curent evidențiat, câteva propoziții înainte și după, ca utilizatorul să vadă ce adaugă sau taie;
- editare hook și caption;
- **„Salvează”** → `PATCH` → indicator „Se re-randează…” → reîncarcă video-ul când e gata.

**Design:** întunecat, curat, ca formularul hackathonului (fundal aproape negru, text alb, un accent de culoare). Video-urile verticale sunt vedetele paginii: grilă de 3–4 pe rând pe desktop.

**Date false pentru început:** până merge pipeline-ul real, pune în `data/jobs/demo/` un `clips.json` scris de mână și 2–3 MP4-uri verticale oarecare. Construiești toată interfața pe ele.

---

### 4.6 Docker și Makefile

**`docker-compose.yml`:** servicii `api`, `worker` (aceeași imagine cu `api`, altă comandă), `redis`, `frontend`. Volum comun pentru `data/`, ca api-ul și worker-ul să vadă aceleași fișiere. Pentru GPU, worker-ul are nevoie de `deploy.resources.reservations.devices` (NVIDIA) — verifică pe laptopul de demo.

**`Makefile`:**
```make
dev:    # api + worker + frontend local, fără docker
up:     # docker compose up --build
test:   # pytest
run:    # python -m app.pipeline.run --video $(VIDEO) --from-step $(FROM)
eval:   # scripturile din eval/
fmt:    # ruff format + ruff check --fix
```

---

### 4.7 Pregătirea demo-ului — tot responsabilitatea ta

1. **2–3 episoade procesate dinainte**, cu rezultatele în cache. La demo deschizi direct pagina lor.
2. **Un video scurt (3–5 min) pentru rularea live**, ca juriul să vadă progresul în timp real.
3. **Test complet pe laptopul de demo**, cu o zi înainte: pornire de la zero, cheile în `.env`, GPU-ul recunoscut.
4. **Plan B:** o înregistrare video a demo-ului, pentru cazul în care pică internetul sau API-ul.
5. **Repetiție** cu toată echipa, de cel puțin 2 ori, cu cronometru.

---

## 5. Legăturile tale cu ceilalți

| Primești | De la cine | Ce |
|---|---|---|
| Funcțiile `run(...)` ale pașilor | Mădălin, Iulian | Le apelezi din orchestrator |
| `clips.json` | Iulian | Îl încarci în DB |
| `out/*.mp4`, `out/*.jpg` | Mădălin | Le servești prin `/media` |
| Dependențele grele (WhisperX, MediaPipe, ffmpeg, fonturi) | Mădălin | Pentru Dockerfile |
| Timpi de procesare | Mădălin, Iulian | Ponderile pentru bara de progres |

| Dai | Cui | Ce |
|---|---|---|
| `run.py` + CLI | Mădălin, Iulian | Ca să-și testeze pașii — **primele ore** |
| `config.py` | Toți | Setările comune |
| Aplicația web | Juriul | Demo-ul |

---

## 6. Ordinea de lucru

1. ☐ `config.py` + `run.py` cu CLI → dat echipei
2. ☐ `models.py`, `db.py`, `main.py` cu `/api/health`
3. ☐ Date false în `data/jobs/demo/`
4. ☐ Frontend: Upload → Job → grila de clipuri, pe date false
5. ☐ `worker.py` + `POST /api/jobs` + polling → pipeline real pornit din browser
6. ☐ `ClipCard` complet (copiere, download, motiv)
7. ☐ `ClipEditor` + `PATCH` + re-render
8. ☐ docker-compose, testat de la zero
9. ☐ Pregătirea demo-ului

## 7. Gata când

- Cineva din afara echipei urcă un video și primește clipuri **fără să-i explici nimic**.
- Progresul se vede în timp real, iar erorile apar clar, nu ca un ecran blocat.
- Editarea unui clip îl re-randează și afișează noua versiune.
- `docker compose up` pornește totul pe laptopul de demo.

## 8. Comenzi utile

```bash
# backend local
uvicorn app.main:app --reload --port 8000
rq worker --url redis://localhost:6379

# redis local rapid
docker run -d -p 6379:6379 redis:7

# frontend
cd frontend && npm install && npm run dev

# test rapid de upload
curl -F "file=@data/test/scurt.mp4" http://localhost:8000/api/jobs
```

## 9. La pitch

Tu conduci **demo-ul live**: urci un video, arăți progresul, apoi grila de clipuri, deschizi unul, arăți „de ce l-am ales”, editezi un timp și arăți re-render-ul. E partea care transformă ideea în ceva ce juriul își imaginează că ar folosi chiar mâine.
