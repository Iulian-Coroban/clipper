# API — Clipper backend

Pentru Tănase (și pentru frontend în general). Toate exemplele de mai jos
sunt **reale**, luate dintr-o rulare efectivă pe `data/research/episodes/alex-botea-vs-sorinel-pustiu-.../transcript.json`,
pe un job cu `mode="transcript"` (vezi `POST /api/jobs/from-transcript`).
Job-ul s-a oprit la pasul `reframe` (nu e implementat încă — e al lui
Mădălin), dar `segment → select → refine` au mers, deci `clips.json` există
și e vizibil prin `GET /api/jobs/{id}/clips`, chiar dacă job-ul e `failed`.

## Pornire locală (fără Docker)

```bash
# 1. Redis (ai nevoie de un server redis pe 6379; cel mai simplu local e Docker/Podman)
docker run -d --name clipper-redis -p 6379:6379 redis:7-alpine

# 2. Backend — din RĂDĂCINA proiectului (nu din backend/!), cu venv-ul activat
cd backend && python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cd ..                      # înapoi în rădăcină — important, vezi nota de mai jos

cp .env.example .env       # completează ANTHROPIC_API_KEY etc.

# 3. API
make dev
# echivalent: uvicorn app.main:app --reload --app-dir backend

# 4. Worker (alt terminal, tot din rădăcină, cu venv-ul backend activat)
make worker
# echivalent: python -m app.worker
```

**De ce din rădăcină, nu din `backend/`:** `DATA_DIR` din `.env` e o cale
relativă (`data`) — trebuie rezolvată relativ la rădăcina proiectului (unde
e folderul `data/`), nu la `backend/`. API-ul și worker-ul trebuie să vadă
*același* `data/` și *aceeași* bază SQLite (`data/clipper.db`). Pachetul
`app` e importabil din orice director grație instalării editabile
(`pip install -e`), așa că nu ai nevoie de `cd backend` ca să rulezi `uvicorn`
sau `python -m app.worker`.

În Docker nu e nicio diferență de făcut — `docker-compose.yml` pornește deja
totul cu `WORKDIR /app` = rădăcina montată corect (`make up`).

## Endpoint-uri

### `GET /api/health`

```json
{"status": "ok"}
```

### `POST /api/jobs`

Upload multipart cu videoclipul sursă (`mode="full"`, rulează toți pașii,
de la `ingest`). Fișierul e salvat pe bucăți (streaming), nu încărcat tot în
memorie.

```bash
curl -X POST http://localhost:8000/api/jobs -F "file=@episod.mp4"
```

```json
{"id": "46acd9eee142"}
```

### `POST /api/jobs/from-transcript`

Primește un `transcript.json` existent (opțional și videoclipul sursă) și
rulează doar `segment → select → refine → ...`. E modul de demo, folosit
cât timp `reframe`/`subtitles`/`render` nu sunt gata.

```bash
curl -X POST http://localhost:8000/api/jobs/from-transcript \
  -F "transcript=@data/research/episodes/.../transcript.json"
```

```json
{"id": "46acd9eee142"}
```

### `GET /api/jobs`

Listă cu cele mai recente joburi, pentru secțiunea „Videoclipuri recente” din
pagina de upload.

```bash
curl "http://localhost:8000/api/jobs?limit=5"
```

```json
{
  "jobs": [
    {
      "id": "46acd9eee142",
      "filename": "episod.mp4",
      "status": "done",
      "step": null,
      "progress": 100.0,
      "created_at": "2026-12-12T20:35:29.123456+00:00",
      "clip_count": 3,
      "thumb_url": "/media/jobs/46acd9eee142/out/c1.jpg?v=1"
    }
  ]
}
```

`limit` (query param, opțional): implicit 10, maxim 50 (valorile în afara
intervalului sunt plafonate, nu dau eroare). Sortate descrescător după
`created_at`. `clip_count` e numărul de rânduri `Clip` din DB pentru acel
job (nu neapărat toate randate încă). `thumb_url` e cel al primului clip
din DB (în ordinea în care au fost scrise de `refine`), `null` dacă jobul
n-are încă niciun clip sau primul clip n-are încă `out/{id}.jpg` pe disc.

**Ce NU apare în listă:**
- joburile `failed` (rămân accesibile direct, prin `GET /api/jobs/{id}`);
- joburile `queued`/`running` fără nicio actualizare de peste o oră — la
  fiecare cerere a acestui endpoint, `app.worker.mark_stale_jobs_failed()`
  le marchează `failed` (eroare `"întrerupt (worker repornit)"`) înainte de
  a construi lista, ca un worker omorât/repornit în mijlocul unui job să nu
  lase un rând "running" etern în listă. Verificarea se face la fiecare
  cerere, nu doar la pornirea worker-ului, ca să se autocorecteze chiar
  dacă worker-ul nu repornește curând.

### `GET /api/jobs/{id}`

```bash
curl http://localhost:8000/api/jobs/46acd9eee142
```

```json
{
  "id": "46acd9eee142",
  "status": "failed",
  "step": "reframe",
  "progress": 60.0,
  "error": "pasul 'reframe' nu e implementat încă"
}
```

`status`: `queued` | `running` | `done` | `failed`. Când e `failed` pentru
că un pas încă nu e implementat, `error` e exact mesajul ăsta — frontendul
poate să-l arate ca atare, nu e un crash.

### `GET /api/jobs/{id}/clips`

Citește din DB (sincronizată de worker după `refine`, și de `PATCH
/api/clips/{id}` la fiecare editare). `video_url`/`thumb_url` sunt `null`
cât timp `out/{clip_id}.mp4`/`.jpg` nu există pe disc (încă nerandate);
`source_url` e `null` dacă nu există `input.mp4` (cazul modului
`from-transcript` fără video atașat) — **când `video_url` e `null` dar
`source_url` nu, frontendul poate reda clipul direct din `source_url`,
între `start` și `end`.**

```bash
curl http://localhost:8000/api/jobs/46acd9eee142/clips
```

```json
{
  "clips": [
    {
      "id": "46acd9eee142_c1",
      "clip_id": "c1",
      "job_id": "46acd9eee142",
      "start": 2029.4,
      "end": 2058.639,
      "segments": ["S543", "S544", "S545", "S546", "S547", "S548", "S549", "S550", "S551"],
      "hook": "Ce notă îți dai ca lăutar? Răspunsul te surprinde",
      "caption": "Sorinel Puștiu la detectorul de minciuni: ce notă își dă ca lăutar și ce spune despre împrumuturi. #Poligraf",
      "hashtags": ["#Poligraf", "#Manele", "#SorinelPustiu", "#Interviu"],
      "reason": "Întrebare directă, răspuns sincer și un verdict scurt, ușor de înțeles fără context.",
      "score": 0.6,
      "version": 1,
      "video_url": null,
      "thumb_url": null,
      "source_url": null
    },
    {
      "id": "46acd9eee142_c2",
      "clip_id": "c2",
      "job_id": "46acd9eee142",
      "start": 336.6,
      "end": 352.24,
      "segments": ["S78", "S79", "S80", "S81", "S82", "S83"],
      "hook": "Faima sau tatăl? Alegerea a fost clară",
      "caption": "Faima sau relația cu tatăl? Răspunsul care i-a lăsat pe toți fără cuvinte. Poligraf. #Poligraf",
      "hashtags": ["#Poligraf", "#Manele", "#Familie"],
      "reason": "Dilemă emoțională clară, răspuns scurt și sincer, cu un final tăios: „Ai renunțat la faimă”.",
      "score": 0.6,
      "version": 1,
      "video_url": null,
      "thumb_url": null,
      "source_url": null
    }
    // ... încă 6 clipuri, la fel structurate (c3-c8)
  ]
}
```

Notă importantă pentru `id`: **nu** e `clip_id`-ul din `clips.json` (`c1`,
`c2`, ...) — e `{job_id}_{clip_id}` (unic global, pentru că `PATCH
/api/clips/{id}` nu primește și `job_id` separat în path). `clip_id`
(câmpul separat) e porțiunea scurtă, pentru link-urile media.

### `GET /api/jobs/{id}/transcript`

Returnează `transcript.json` ca atare (contractul `Transcript`
din `schemas.py`): `{"language": "ro", "duration": ..., "words": [...]}`
(peste 7600 de cuvinte pentru episodul de test — prea mare ca să-l punem
aici întreg).

### `PATCH /api/clips/{id}`

Body: orice combinație din `start`, `end`, `hook`, `caption` (toate
opționale). Dacă `start`/`end` se schimbă: `version` crește, modificarea se
sincronizează și în `clips.json`, și se pune în coadă
`app.worker.rerender_clip(job_id, clip_id)`.

**Doar text** (nu crește versiunea, nu re-randează):
```bash
curl -X PATCH http://localhost:8000/api/clips/46acd9eee142_c7 \
  -H "Content-Type: application/json" \
  -d '{"hook": "Cum se numește piesa, de fapt?"}'
```
```json
{
  "id": "46acd9eee142_c7", "clip_id": "c7", "job_id": "46acd9eee142",
  "start": 2287.52, "end": 2307.68,
  "hook": "Cum se numește piesa, de fapt?",
  "...": "...", "version": 1,
  "video_url": null, "thumb_url": null, "source_url": null
}
```

**Timpi schimbați** (versiunea crește, se pune rerender în coadă):
```bash
curl -X PATCH http://localhost:8000/api/clips/46acd9eee142_c7 \
  -H "Content-Type: application/json" \
  -d '{"start": 2287.0, "end": 2305.0}'
```
```json
{"...": "...", "start": 2287.0, "end": 2305.0, "version": 2, "...": "..."}
```

**Validare** (`400`, cu mesaj clar în `detail`):
- `start >= end`
- durata în afara `[5, 90]` secunde — ex. (`start=100, end=102` → 2s):
  ```json
  {"detail": "durata clipului trebuie să fie între 5 și 90 de secunde (are 2.0s)"}
  ```
- în afara duratei episodului (dacă avem `meta.json` sau `transcript.json`
  cu `duration` — altfel nu putem valida limita și o lăsăm trece)

## Fișiere statice (`/media`)

`data/` e montat pe `/media` (`StaticFiles`, `check_dir=False` — nu crapă
dacă folderul nu există încă). `video_url`/`thumb_url`/`source_url` din
`GET .../clips` sunt căi relative sub `/media`, cu `?v={version}` pentru
cache-busting după re-render.

## CORS

Permis doar `http://localhost:5173` (frontend-ul de dezvoltare).

## Frontend — `vite.config.ts`

**Verificat, nu trebuie nimic adăugat.** `frontend/vite.config.ts` are deja
proxy-ul corect:

```ts
server: {
  proxy: {
    "/api": "http://localhost:8000",
  },
},
```

(nu există proxy separat pentru `/media`, dar `api.ts` poate construi
URL-uri absolute `http://localhost:8000/media/...` pentru video/thumb, sau
se adaugă și acolo un proxy similar când e nevoie).
